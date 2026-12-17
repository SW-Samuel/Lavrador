# Arquitetura

## Ciclo do agente (`src/hmai/core/agent.py`)

```
 ┌────────────┐   ┌────────────┐   ┌──────────────┐   ┌──────────┐   ┌──────────────┐
 │ 1 Capturar │ → │ 2 Perceber │ → │ 3 Estado     │ → │ 4 Memória│ → │ 5-6 Decidir  │
 │ WindowCap. │   │ Perceiver  │   │ GameState    │   │ SQLite   │   │ Reasoner +   │
 └────────────┘   └────────────┘   └──────────────┘   └──────────┘   │ Planner      │
        ↑                                                            └──────┬───────┘
        │         ┌──────────────┐   ┌──────────────┐   ┌──────────────┐    │
        └──────── │ 9 Aprender   │ ← │ 8 Verificar  │ ← │ 7 Executar   │ ←──┘
                  │ Evaluator    │   │ checkpoints  │   │ Executor +   │
                  └──────────────┘   │ cena final   │   │ RoutineRunner│
                                     └──────────────┘   └──────────────┘
```

Threads: **principal** (ciclo), **hotkeys** (polling `GetAsyncKeyState`, ~30 ms) e **dashboard** (HTTP).
Pausado, o ciclo continua capturando e percebendo (a cada 0,5 s) para o estado nunca ficar velho, e ao retomar ele
reobserva antes de agir.

## Percepção (`perception/`)

| Detector | Como | Confiança |
|---|---|---|
| Tela preta | brilho médio < `black_threshold` | 1,0 |
| Cena | assinatura = histograma HSV (raiz) + miniatura 16×12 normalizada; kNN por rótulo sobre exemplos de `data/templates/scenes/` | similaridade; rejeita abaixo de 0,80 ou com margem < 0,015 para o 2º rótulo (ambíguo) |
| Diálogo (aprendido) | kNN da ROI contra `dialog/` e `no_dialog/` | até 1,0 |
| Diálogo (heurística) | borda horizontal longa + componentes tipo texto + painel uniforme + baixa densidade de bordas | limitada a 0,6 |
| Objetos | `matchTemplate` multi-escala sobre `objects/*.png` (`choice_cursor` ativa detecção de escolha) | correlação normalizada |
| HUD | Tesseract nas ROIs calibradas, a cada 2 s | média da confiança das palavras |
| Mudança | diferença média de miniaturas em escala de cinza | — |

## Decisão (`intelligence/reasoner.py`, `planning/planner.py`)

1. **Reflexos de segurança**: tela preta → esperar; diálogo de salvamento ou com escolha → pausar; diálogo
   confiável → avançar; diálogo incerto → reobservar; cena desconhecida → reobservar, e depois de N vezes, pausar.
2. **Deliberação**: para cada atividade do catálogo, o planejador checa autorização, flag diária, espera, janela de
   horário, requisitos (inventário, plantações, detecções, estação), existência da rotina, status de regravação e
   rota até o local (Dijkstra). A utilidade é calculada assim:

   `base × peso_do_objetivo × fator_horário × (0,5 + sucesso_aprendido) − custo_deslocamento + bônus`

   Os bônus cobrem estoque para vender, morador nunca visitado, eficiência histórica, novidade da exploração e hora
   tardia para dormir. Dormir só fica disponível quando já é tarde ou quando não há mais tarefas pendentes.
3. **Conselheiro opcional (Ollama)**: recebe o estado e as k melhores candidatas e precisa responder com o id de uma
   delas. Se a resposta não estiver na lista, falhar ou estourar o tempo, vale a decisão determinística.

## Execução e verificação (`core/executor.py`, `navigation/routines.py`)

Uma rotina é uma lista de segmentos. Cada segmento é uma linha do tempo de botões (com sobreposição) seguida, se
houver, de um checkpoint visual (cena esperada, confiança mínima e tempo limite). Rotas também verificam a cena final.
Se algo falha, a execução para na hora, registra o ponto exato da falha e não aplica nenhum efeito.

Os efeitos de uma atividade bem-sucedida são aplicados ao estado e à memória: flags do dia, inventário, rega,
plantio, cuidado com animais, conversa e avanço do dia (ao dormir).

## Controle (`controller/`)

Toda espera é fatiada em pedaços de 10 ms e checa o `gate`. Quando você pausa, `AgentControl.pause()` limpa o gate
e chama `release_all()` diretamente, da thread das hotkeys. Assim as teclas são soltas mesmo no meio de um `hold`.
Antes de cada comando, o controlador garante que o PCSX2 está em foco. Se não conseguir focar, interrompe e o
agente pausa.

## Aprendizado (`learning/evaluator.py`)

- Posterior Beta(sucessos+1, falhas+1) por atividade, por faixa de 3 horas quando houver ≥ 3 amostras.
- Três falhas seguidas colocam a atividade em espera por 20 ciclos.
- Três falhas em 5 execuções marcam a rotina como `needs_rerecord`, o que a remove do grafo e do planejamento.
- Quando uma faixa horária nunca funcionou depois de 3 tentativas, isso vira uma lição registrada.
- O aprendizado altera **somente dados** (SQLite). O código nunca é modificado automaticamente.

## Memória (`memory/database.py`)

Tabelas: `sessions`, `progress`, `calendar`, `daily_flags`, `inventory`, `animals`, `crops`, `relationships`,
`locations`, `tasks`, `decisions`, `outcomes`, `errors` (inclui lições) e `routine_status`. O banco usa WAL e
uma conexão com lock, compartilhada pelo ciclo e pelo painel.
