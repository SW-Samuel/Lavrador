# Conhecimento do jogo: A Wonderful Life Special Edition (PS2)

Fonte de verdade para o agente: [data/knowledge/game.yaml](../data/knowledge/game.yaml) e
[data/knowledge/activities.yaml](../data/knowledge/activities.yaml). Este documento explica o critério usado.

## Critério de status

| Status | Significado | Como o agente usa |
|---|---|---|
| `sourced` | confirmado por fonte publicada (URL no YAML) | regra |
| `community` | relatado por guias e fãs, muitas vezes sobre o GameCube ou o remake *Story of Seasons: A Wonderful Life* | padrão provisório |
| `hypothesis` | suposição operacional que **precisa** de teste in-game | padrão inicial, substituído pela observação |

## Diferenças PS2 (SE) × GameCube: confirmadas

- Lumina foi adicionada como pretendente, além de Celia, Muffy e Nami.
- Na SE é possível ter uma filha (gênero do filho).
- Plantações, animais e festivais são essencialmente os mesmos do GameCube.

Fontes: Wikipedia ("Harvest Moon: A Wonderful Life"), MobyGames (Special Edition) e Prima Games (retrospectiva de 20 anos).

## Relatos da comunidade (confirmar na SE)

- Sementes básicas são vendidas na fazenda de Vesta, que não vende híbridos.
- Plantas fora da estação morrem em poucos dias.
- A cor do solo indica a necessidade de rega.
- No início do jogo só é possível enviar ovos e leite (citado por um FAQ da era PS2; pode estar incompleto).

## Hipóteses que precisam de teste

| Hipótese | Teste sugerido |
|---|---|
| Cada estação tem 10 dias | dormir vários dias e ler a data (OCR ou observação) |
| A história avança em capítulos | observar telas de transição |
| O jogo começa com uma vaca | olhar o estábulo no dia 1 de um save novo |
| O save é feito pelo diário em casa, e dormir não salva | **crítico**: testar num memory card de testes |
| ✕ confirma e avança diálogo, △ cancela, Start abre o menu | `tools/diagnose.py --test-input` |

## O que está deliberadamente vazio

`crops` (espécies, estações, dias de crescimento), `events` (datas dos festivais) e preços **não foram verificados
para a SE** e por isso não foram preenchidos. Preencha-os com `status` adequado depois de verificar no jogo. O
planejador passa a usá-los na hora: eventos do dia viram atividades `event_<id>` de prioridade máxima.
