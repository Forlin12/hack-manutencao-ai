"""Árvore de Decisão Nível 1 (Triagem do Operador) — RC1-50P-16001.

Permite que o operador resolva ocorrências simples e seguras (ar, reconhecimento no IHM,
desobstrução de esteira NIO, posicionamento de peça) antes de escalar problemas complexos
para a Manutenção / IA Técnica.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class TreeOption:
    label: str
    next_node_id: str


@dataclass
class TreeNode:
    node_id: str
    title: str
    question: str = ""
    options: List[TreeOption] = field(default_factory=list)
    # Folha de resolução (quando não há mais perguntas)
    outcome_type: Optional[str] = None  # "operator_ok" | "escalate"
    instructions: List[str] = field(default_factory=list)
    safety_note: str = ""
    escalation_prompt: str = ""


OPERATOR_TREE: Dict[str, TreeNode] = {
    "root": TreeNode(
        node_id="root",
        title="Triagem Rápida do Operador",
        question="Qual sintoma está acontecendo agora na máquina?",
        options=[
            TreeOption("🚪 Porta de segurança não abre (T1, T2, T3 ou elevatória)", "door_type"),
            TreeOption("▶️ Máquina não inicia o ciclo / parou no meio", "no_start_hmi"),
            TreeOption("💨 Falta de ar comprimido / pressão baixa", "air_gauge"),
            TreeOption("📦 Empurrador ou esteira de descarte (NIO) parou", "nio_clear"),
            TreeOption("🏷️ Gravadora (Borries) ou Câmera/Leitor dando NOK", "marking_piece"),
            TreeOption("🤖 Alarme no Robô (DX200), Inversor ou Disjuntor", "robot_or_electric"),
        ],
    ),

    # --- 1. PORTA DE SEGURANÇA ---
    "door_type": TreeNode(
        node_id="door_type",
        title="Porta de Segurança",
        question="Qual tipo de porta não abre?",
        options=[
            TreeOption("Porta com chave Euchner MGB (T1, T2, T3)", "door_mgb_hmi"),
            TreeOption("Porta elevatória pneumática (área de inserção)", "door_lift_air"),
        ],
    ),
    "door_mgb_hmi": TreeNode(
        node_id="door_mgb_hmi",
        title="Liberação no IHM (Euchner MGB)",
        question="A máquina está em parada segura (Home) e você já reconheceu os erros na 'Fault page' / acionou 'Unlocking safety doors' (ou chave 'Set up')?",
        options=[
            TreeOption("Não — ainda não fiz esse procedimento no IHM", "res_door_mgb_op"),
            TreeOption("Sim — já fiz, apertei o botão amarelo S2 e não abriu", "door_mgb_led"),
        ],
    ),
    "res_door_mgb_op": TreeNode(
        node_id="res_door_mgb_op",
        title="Procedimento de Abertura Segura (Operador)",
        outcome_type="operator_ok",
        instructions=[
            "No IHM principal, abra a tela **`Fault page`** e reconheça eventuais erros ou emergências.",
            "Acione **`Unlocking safety doors`** (ou gire a chave seletora para **`Set up`**).",
            "Pressione o **botão amarelo (`S2`)** na própria chave da porta para destravar.",
            "Se ainda não abrir após isso, volte e escolha **Sim** para checar o sensor/LED.",
        ],
        safety_note="As chaves MGB-L1 travam por mola: sem liberação segura do CLP (24V), a porta não destrava.",
    ),
    "door_mgb_led": TreeNode(
        node_id="door_mgb_led",
        title="Verificação Visual da Chave MGB",
        question="Há sujeira/obstrução visível na região da lingueta da porta ou o LED 'DIA' na chave está vermelho/piscando?",
        options=[
            TreeOption("Havia sujeira/obstrução — limpei e destravou", "res_door_cleaned"),
            TreeOption("Está limpa, ou o LED DIA segue vermelho/sem abrir", "esc_door_mgb"),
        ],
    ),
    "res_door_cleaned": TreeNode(
        node_id="res_door_cleaned",
        title="Resolvido pelo Operador",
        outcome_type="operator_ok",
        instructions=[
            "Mantenha a área da lingueta da chave Euchner MGB livre de poeira/resíduos de manta.",
            "Feche a porta firmemente, reconheça a `Fault page` e retome o ciclo normalmente.",
        ],
    ),
    "esc_door_mgb": TreeNode(
        node_id="esc_door_mgb",
        title="Escalar para Manutenção — Trava Euchner MGB",
        outcome_type="escalate",
        instructions=[
            "Não force a maçaneta nem tente abrir o painel elétrico.",
            "Chame a Manutenção informando qual porta (**T1, T2 ou T3**) está travada e a cor do LED **`DIA`**.",
        ],
        escalation_prompt="A porta de segurança Euchner MGB não abre mesmo após reconhecer a Fault page, acionar Unlocking safety doors e pressionar o botão amarelo S2.",
    ),
    "door_lift_air": TreeNode(
        node_id="door_lift_air",
        title="Porta Elevatória Pneumática",
        question="O ar comprimido está aberto em 6 bar e a barra de parada de emergência da porta elevatória está livre?",
        options=[
            TreeOption("Não — pressão baixa ou barra de emergência acionada", "res_door_lift_op"),
            TreeOption("Sim — 6 bar OK e barra livre, mas não sobe", "esc_door_lift"),
        ],
    ),
    "res_door_lift_op": TreeNode(
        node_id="res_door_lift_op",
        title="Ajuste de Ar / Emergência (Operador)",
        outcome_type="operator_ok",
        instructions=[
            "Abra o registro geral de ar na unidade de manutenção central (`=PN/1`) e ajuste para **6 bar**.",
            "Confira se a barra de parada de emergência na porta elevatória não está pressionada/travada.",
            "Reconheça os erros na `Fault page` do IHM.",
        ],
    ),
    "esc_door_lift": TreeNode(
        node_id="esc_door_lift",
        title="Escalar para Manutenção — Porta Elevatória",
        outcome_type="escalate",
        instructions=[
            "Comunique a Manutenção para verificar a válvula **`=PN/2`** (`EINZELVENTIL HUBTUER`) e o relé **`=SS1/14`**.",
        ],
        escalation_prompt="Porta elevatória pneumática não abre mesmo com 6 bar no manômetro e barra de emergência livre (=SS1/14, =PN/2).",
    ),

    # --- 2. NÃO INICIA CICLO ---
    "no_start_hmi": TreeNode(
        node_id="no_start_hmi",
        title="Máquina Não Inicia / Parou no Ciclo",
        question="Existe alguma mensagem ativa na 'Fault page' do IHM ou algum botão de Emergência acionado?",
        options=[
            TreeOption("Sim — havia emergência ou erro para reconhecer", "res_no_start_ack"),
            TreeOption("Não — tudo reconhecido, portas fechadas e 6 bar OK", "no_start_piece"),
        ],
    ),
    "res_no_start_ack": TreeNode(
        node_id="res_no_start_ack",
        title="Procedimento de Partida Segura (Operador)",
        outcome_type="operator_ok",
        instructions=[
            "Destrave qualquer botão de **Parada de Emergência** acionado.",
            "Feche firmemente todas as portas de segurança (`T1`–`T5` e portas de alimentação/saída).",
            "No IHM, entre em **`Fault page`** para reconhecer os erros, pressione **`Home Position`** e depois **`Start`**.",
        ],
    ),
    "no_start_piece": TreeNode(
        node_id="no_start_piece",
        title="Checagem de Peça e Ciclo",
        question="Há alguma peça/manta/monólito mal posicionado na estação de entrada ou no berço?",
        options=[
            TreeOption("Sim — reposicionei a peça e a máquina iniciou", "res_no_start_piece_ok"),
            TreeOption("Não — tudo certo fisicamente e continua sem iniciar", "esc_no_start"),
        ],
    ),
    "res_no_start_piece_ok": TreeNode(
        node_id="res_no_start_piece_ok",
        title="Resolvido pelo Operador",
        outcome_type="operator_ok",
        instructions=[
            "Peça realinhada com sucesso. Observe o próximo ciclo para confirmar leitura normal dos sensores.",
        ],
    ),
    "esc_no_start": TreeNode(
        node_id="esc_no_start",
        title="Escalar para Manutenção — Falha de Partida",
        outcome_type="escalate",
        instructions=[
            "Não force comandos repetidamente. Acione a Manutenção para checar o relé geral de portas (`E0.0`), rearme (`A0.1`) e botão Start (`E1.3`).",
        ],
        escalation_prompt="A máquina não inicia o ciclo após fechar a porta de segurança, reconhecer a Fault page e confirmar 6 bar.",
    ),

    # --- 3. FALTA DE AR ---
    "air_gauge": TreeNode(
        node_id="air_gauge",
        title="Ar Comprimido",
        question="O manômetro da unidade de manutenção central (=PN/1) está marcando 6 bar?",
        options=[
            TreeOption("Não — está abaixo de 6 bar ou registro fechado", "res_air_op"),
            TreeOption("Sim — está em 6 bar, mas a máquina continua com erro de ar", "esc_air"),
        ],
    ),
    "res_air_op": TreeNode(
        node_id="res_air_op",
        title="Restabelecer Pressão de Ar (Operador)",
        outcome_type="operator_ok",
        instructions=[
            "Abra totalmente o registro geral da unidade de manutenção central (`=PN/1`).",
            "Verifique se a linha fabril está pressurizada em **6 bar** (`RC1-50P`, pág. 13).",
            "Reconheça o alarme na `Fault page` do IHM.",
        ],
    ),
    "esc_air": TreeNode(
        node_id="esc_air",
        title="Escalar para Manutenção — Pressostato / Vazamento",
        outcome_type="escalate",
        instructions=[
            "Se o manômetro central marca 6 bar e o erro continua, há possível falha no pressostato geral (`E30.7`) ou vazamento/regulador local fechado.",
        ],
        escalation_prompt="Manômetro central marca 6 bar, mas a máquina continua acusando falta de ar comprimido (verificar E30.7 DRUCKLUFT GESAMTANLAGE e =PN/1).",
    ),

    # --- 4. EMPURRADOR / ESTEIRA NIO ---
    "nio_clear": TreeNode(
        node_id="nio_clear",
        title="Empurrador / Esteira NIO",
        question="A esteira de descarte NIO está cheia de peças, com peça travada ou com o botão de emergência local acionado?",
        options=[
            TreeOption("Sim — retirei as peças / destravei a emergência local", "res_nio_op"),
            TreeOption("Não — esteira vazia e desobstruída, mas empurrador não atua", "esc_nio"),
        ],
    ),
    "res_nio_op": TreeNode(
        node_id="res_nio_op",
        title="Liberação da Esteira NIO (Operador)",
        outcome_type="operator_ok",
        instructions=[
            "Com a máquina parada em segurança, retire as peças do fim da esteira NIO (libera o sensor de esteira cheia `191B6`).",
            "Confirme que o botão de emergência da esteira NIO não está pressionado e reconheça a falha no IHM.",
        ],
    ),
    "esc_nio": TreeNode(
        node_id="esc_nio",
        title="Escalar para Manutenção — Empurrador NIO",
        outcome_type="escalate",
        instructions=[
            "Acione a Manutenção para checar os sensores do cilindro (`191BE0R` / `191BE1V` em `=SS5/191`) e as válvulas `-12Y7`/`-12Y8` (`=PN/9`, `=PN/12`).",
        ],
        escalation_prompt="Empurrador NIO avariado mesmo com a esteira NIO vazia e desobstruída (=SS5/191, E191.0/E191.1, válvulas -12Y7/-12Y8).",
    ),

    # --- 5. GRAVADORA / CÂMERA ---
    "marking_piece": TreeNode(
        node_id="marking_piece",
        title="Gravadora Borries / Câmera DataMatrix",
        question="A peça está suja/mal encaixada ou apareceu apenas um erro pontual de ciclo no display da Borries?",
        options=[
            TreeOption("Sim — reposicionei/limpei a peça (ou apertei F9:Quit na Borries)", "res_marking_op"),
            TreeOption("Não — falha se repete em todas as peças / gravadora parada", "esc_marking"),
        ],
    ),
    "res_marking_op": TreeNode(
        node_id="res_marking_op",
        title="Ajuste de Peça / Reset Borries (Operador)",
        outcome_type="operator_ok",
        instructions=[
            "Confirme que a peça está limpa e bem assentada no dispositivo de fixação.",
            "Se o display do controlador Borries mostrar `Makro Fehler ... F9:Quit`, pressione **`F9`** para reconhecer após corrigir a peça.",
        ],
    ),
    "esc_marking": TreeNode(
        node_id="esc_marking",
        title="Escalar para Manutenção — Gravadora / Leitor",
        outcome_type="escalate",
        instructions=[
            "Não altere parâmetros de layout/foco. Chame a Manutenção informando se falhou a **Gravadora 1**, **Gravadora 2** ou a **Câmera/Leitor ID-40**.",
        ],
        escalation_prompt="Falha recorrente na gravadora Borries ou leitura DataMatrix MicroHAWK ID-40 (=SS5/180-182, E190.0/E190.1).",
    ),

    # --- 6. ROBÔ / INVERSOR / DISJUNTOR ---
    "robot_or_electric": TreeNode(
        node_id="robot_or_electric",
        title="Robô DX200, Inversor ou Disjuntor",
        question="O problema é apenas uma peça caída/torta na garra (visível de fora) ou há código de alarme na tela / disjuntor desarmado?",
        options=[
            TreeOption("Peça torta/caída na garra (sem alarme grave de placa/encoder)", "res_robot_piece"),
            TreeOption("Aparece código de alarme no robô/inversor ou disjuntor caiu", "esc_robot_electric"),
        ],
    ),
    "res_robot_piece": TreeNode(
        node_id="res_robot_piece",
        title="Correção Segura de Peça (Operador)",
        outcome_type="operator_ok",
        instructions=[
            "Solicite abertura segura da porta no IHM (`Unlocking safety doors`), **nunca** entre com o robô em automático.",
            "Remova ou reposicione a peça, feche a porta, reconheça a `Fault page` e envie o robô para **`Home Position`**.",
        ],
    ),
    "esc_robot_electric": TreeNode(
        node_id="esc_robot_electric",
        title="Escalar Imediatamente para Manutenção",
        outcome_type="escalate",
        instructions=[
            "**NÃO abra painéis elétricos (400V AC)** nem religue disjuntores desarmados por conta própria.",
            "Anote o **código exato** exibido no console do robô (ex.: `0010`, `0030`, `0753`, `1325`) ou no visor do inversor e acione a Manutenção.",
        ],
        safety_note="Risco elétrico (400V AC / barramento CC dos servodrives) e perda de referência do robô.",
        escalation_prompt="Alarme no controlador DX200 / inversor / disjuntor desarmado. Informe o código exato exibido na tela.",
    ),
}
