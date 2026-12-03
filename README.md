# 🔧 Assistente de Diagnóstico Industrial com IA — RC1-50P-16001 (`ROHRKAT-ANLAGE`)

Assistente técnico de manutenção industrial **100% em Português** que combina **Grafo Determinístico EPLAN** (extraído diretamente dos 29.818 bookmarks e 173.961 hyperlinks internos do PDF vetorial), **recortes visuais cirúrgicos em 300 DPI sob demanda**, **lookup exato de alarmes** e **busca híbrida nos manuais OEM**.

---

## ✨ O que já vem pronto neste pacote (Plug-and-Play)

- **`data/maintenance.db` (~40 MB — SQLite + FTS5 já indexado):**
  - **1.312 páginas** do esquema mestre EPLAN (`14-01E422737.pdf`, rev. 2022 — Elétrico + Pneumático unificados);
  - **173.961 links de referência cruzada** (97% com coordenadas exatas `highlight(page, bbox)`);
  - **10.364 ocorrências de dispositivos**, **695 canais de E/S do CLP (`=UESI`)**, **1.019 conexões de bornes (`KLEMMENPLAN`)** e **19.985 itens de BOM (`STUECKLISTE`)**;
  - **5.470 entradas de alarmes do robô Yaskawa DX200** (`1.252` códigos únicos);
  - **36 falhas estruturadas** dos equipamentos confirmados na BOM da máquina (**SEW MOVIDRIVE MDX61B**, **Siemens SIRIUS 3RM1**, **Siemens S7-300/ET 200SP** e **Rittal SK `A1`–`A19`**);
  - **830 trechos indexados** dos 6 manuais OEM (`RC1-50P`, `Borries`, `Euchner MGB`, `Flintec FT-10`, `MicroHAWK ID-40`, `Rittal SK`);
  - **Glossário De-Para interno (`PT ↔ DE ↔ EN`)** para consultar documentação em alemão/inglês nos bastidores e responder **exclusivamente em Português**.
- **`docs/14-01E422737.pdf` (31 MB):** PDF vetorial mestre usado em tempo real para gerar recortes nítidos em **300 DPI** com destaque vermelho sobre o componente/referência cruzada.
- **Guardrail determinístico de segurança de vida:** detecta emergências críticas (incêndio, fumaça, choque elétrico, esmagamento) e dispara imediatamente o protocolo de segurança e pontos reais de seccionamento (`EMERGENCY STOP`, 400V AC, `=PN/1`).

---

## 📊 Resultados Validados (`benchmark_100.py`)

- **100 / 100 (100,0%) de acerto** em 10 categorias reais de manutenção (Robô DX200, SEW MDX61B, Esteiras/3RM1/F023, CLP/PROFINET/I-O, Pneumática, Segurança Euchner MGB, Climatizador Rittal, Periféricos OEM, Bornes/BOM e Guardrails/Multi-turno);
- **Latência média de busca:** **`36,9 ms`** (p50 `32,8 ms`, p95 `78,0 ms`);
- **Latência de recorte 300 DPI:** **`~550 ms`** sob demanda;
- **0 falsos positivos** em códigos/disjuntores inexistentes (`F999`, `9876`, `QF999`).

---

## 🚀 Como Rodar em 3 Comandos (Windows / Linux / macOS)

> Requisito: **Python 3.10+**

### Windows (PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\streamlit run app.py
```

### Linux / macOS
```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
./.venv/bin/streamlit run app.py
```

Depois abra no navegador: **http://localhost:8501**

---

## 🧠 Ativando o Gemini / OpenAI (Leitura Visual VLM dos Recortes 300 DPI)

O aplicativo funciona **imediatamente mesmo sem chave de API** (no *Modo Local Estruturado*, exibindo diagnósticos, citações e recortes 300 DPI).

Para ativar tradução técnica fluida, diagnóstico interativo avançado e **leitura visual VLM** dos contatos NA/NF, pinos e cores de fios nos recortes 300 DPI:
1. Copie `.env.example` para `.env` e adicione `GEMINI_API_KEY=...` (recomendado: **`gemini-2.5-flash`**, rápido e multimodal) ou `OPENAI_API_KEY=...`; **ou**
2. Selecione **Google Gemini** ou **OpenAI** diretamente na barra lateral do Streamlit e cole sua chave.

---

## 🧪 Rodar a Bateria Automatizada de 100 Perguntas

```powershell
.\.venv\Scripts\python benchmark_100.py
```
O relatório detalhado é salvo em `data/benchmark_100_report.json`.

---

## 📁 Estrutura do Projeto

```text
hack-manutencao-ai/
├── app.py                  # Interface Web Streamlit (100% em Português)
├── benchmark_100.py        # Suíte automatizada de 100 perguntas reais
├── test_e2e.py             # Teste rápido de 6 cenários ponta a ponta
├── ingest.py               # Ingestão offline Fase 1 (EPLAN + DX200)
├── ingest_phase2.py        # Ingestão offline Fase 2 (Manuais OEM + CLP/Drives)
├── requirements.txt        # Dependências Python
├── .env.example            # Modelo de configuração de API keys
├── data/
│   └── maintenance.db      # Banco SQLite + FTS5 pronto para uso
├── docs/
│   └── 14-01E422737.pdf    # Esquema EPLAN vetorial para recortes 300 DPI
└── src/
    ├── config.py           # Caminhos portáveis e regra de idioma PT
    ├── glossary.py         # Tabela De-Para PT <-> DE <-> EN
    ├── plc_drive_catalog.py# Catálogo SEW MDX61B, Siemens 3RM1/S7 e Rittal
    ├── eplan_cropper.py    # Renderizador cirúrgico em 300 DPI
    ├── retriever.py        # Motor de busca SQLite + Grafo EPLAN + Recortes
    └── agent.py            # Orquestrador PT + VLM + Guardrail de Emergência
```
