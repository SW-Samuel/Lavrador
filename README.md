<p align="center">
  <img src="docs/images/banner.svg" alt="Lavrador" width="100%">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/licença-MIT-3ddc97?style=flat-square" alt="Licença MIT"></a>
  <img src="https://img.shields.io/badge/python-3.12-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/plataforma-Windows%2010%20%7C%2011-0078D6?style=flat-square" alt="Windows 10 | 11">
  <img src="https://img.shields.io/badge/emulador-PCSX2-0A4FA6?style=flat-square" alt="PCSX2">
  <img src="https://img.shields.io/badge/LLM-Ollama%20(local)-111111?style=flat-square" alt="Ollama local">
  <img src="https://img.shields.io/badge/status-experimental-f0ad4e?style=flat-square" alt="Status experimental">
</p>

<p align="center">
  <b>Agente autônomo que aprende a jogar <i>Harvest Moon: A Wonderful Life</i> (PS2) a partir da imagem da tela,<br>
  sem ler a memória do emulador, sem rotas pré-programadas e sem serviços pagos.</b>
</p>

<p align="center">
  <a href="#visão-geral">Visão geral</a> ·
  <a href="#funcionalidades">Funcionalidades</a> ·
  <a href="#arquitetura">Arquitetura</a> ·
  <a href="#instalação">Instalação</a> ·
  <a href="#uso">Uso</a> ·
  <a href="#status-do-projeto">Status</a> ·
  <a href="#roteiro">Roteiro</a>
</p>

---

## Visão geral

O **Lavrador** é um agente de IA que joga *Harvest Moon: A Wonderful Life Special Edition* no emulador PCSX2.
Ele começa sem nenhum conhecimento prévio da interface e aprende por experimentação:

- testa os botões e **mede o efeito** de cada um na tela;
- reconhece lugares pela aparência e **constrói um mapa** do mundo;
- grava as sequências de comandos que levam de um lugar a outro como **rotas reproduzíveis**;
- usa um **modelo de visão local** para ler perguntas e tomar decisões no jogo.

Tudo roda na máquina do usuário, com bibliotecas de código aberto.

<p align="center">
  <img src="docs/images/print.png" alt="Painel de monitoramento do Lavrador" width="92%">
  <br>
  <sub>Painel de monitoramento: quadro atual do jogo, lugar reconhecido com a confiança, objetivo corrente e a justificativa de cada atividade.</sub>
</p>

## Funcionalidades

| Módulo | Descrição |
|---|---|
| **Captura** | Lê a janela do PCSX2 a ~20 fps via Win32 `PrintWindow`, mesmo com a janela coberta, e recorta só a área do jogo. |
| **Percepção** | Assinaturas visuais para reconhecer lugares, detector de diálogo calibrado em capturas reais e detecção de mudança entre quadros. |
| **Aprendizado motor** | Descobre por experimento qual botão avança o diálogo e como cada direção afeta a câmera (correlação de fase). |
| **Descoberta do mundo** | Separa os lugares pelas transições de tela, monta o grafo de conexões e explora com uma política de curiosidade (UCB). |
| **Navegação** | Repete as rotas descobertas e verifica pontos de controle visuais durante o trajeto. O caminho é calculado com Dijkstra, levando em conta a porta de entrada. |
| **Leitura de tela** | Um modelo de visão local (`qwen2.5vl:3b` via Ollama) lê as perguntas, as opções e a tela de nome nos momentos de decisão. |
| **Planejamento** | Escolhe a atividade por utilidade (horário, estação, inventário, histórico de sucesso), com aprendizado bayesiano por faixa de horário. |
| **Memória** | Guarda lugares, rotas, decisões, lições e desempenho em SQLite. |
| **Painel** | Servidor HTTP local com o estado, o mapa aprendido, o ranking de atividades e o histórico de decisões. |

## Arquitetura

```mermaid
flowchart LR
    G[PCSX2] -->|quadros| P[Percepção]
    P --> S[Estado do jogo]
    S --> R{Raciocínio}
    R -->|reflexo| X[Executor]
    R -->|decisão com texto| V[Leitura de tela<br/>LLM de visão local]
    R -->|deliberação| PL[Planejador]
    PL --> E[Explorador]
    PL --> N[Navegação]
    V --> X
    E --> X
    N --> X
    X -->|comandos| G
    E --> M[(Memória SQLite)]
    N --> M
    M --> PL
```

Ciclo de controle: **observar → interpretar → decidir → executar → verificar → aprender**.
A visão roda em uma thread própria, então as decisões usam sempre o quadro mais recente, sem pausas para capturar.

## Segurança

O agente foi projetado para não colocar o progresso do jogador em risco:

- **Inicia pausado.** `F6` inicia ou retoma, `F7` pausa e solta todas as teclas imediatamente, `F8` encerra.
- **Nunca salva sem autorização** (`safety.allow_save: false`). Em perguntas de salvamento, o código força a recusa, independentemente da sugestão do modelo.
- **Backup automático** dos memory cards a cada inicialização.
- **Saídas do modelo validadas:** o LLM só escolhe entre índices e botões de uma lista fechada.
- **Sem dependência de rede** depois da instalação.

## Requisitos

| Item | Versão / observação |
|---|---|
| Windows | 10 ou 11 |
| Python | 3.12 |
| PCSX2 | Qt, com o jogo rodando em janela |
| Jogo | *Harvest Moon: A Wonderful Life Special Edition* (PS2, NTSC-U), cópia própria |
| Ollama *(opcional)* | Para leitura de tela. GPU recomendada (~1 s por leitura com `qwen2.5vl:3b`) |

## Instalação

```powershell
git clone https://github.com/SW-Samuel/Lavrador.git
cd Lavrador
python -m pip install -r requirements.txt
```

**Modelo de visão (opcional, recomendado):**

```powershell
ollama pull qwen2.5vl:3b
```

Sem o modelo, o agente continua operando, mas não lê o texto das perguntas e usa a opção padrão.

**Configuração do PCSX2:**

1. Use um memory card dedicado aos testes.
2. Gere e instale o perfil de entrada por teclado (as ligações atuais do controle são preservadas):
   ```powershell
   python tools/make_input_profile.py --install
   ```
   Em seguida, selecione o perfil **HMAI-Keyboard** em *Configurações → Controles*.
3. Execute o jogo em modo janela.

## Uso

```powershell
python tools/diagnose.py --test-input cross   # valida janela, captura e entrada
python main.py                                # inicia o agente e o painel (http://127.0.0.1:8765)
```

Com o foco na janela do jogo, pressione `F6` para iniciar.

| Opção | Descrição |
|---|---|
| `--dry-run` | Decide normalmente, mas não envia comandos ao jogo |
| `--source PASTA` | Roda offline sobre uma pasta de imagens |
| `--config ARQ` | Usa outro arquivo de configuração |
| `--ollama` | Ativa o conselheiro de planejamento por LLM nesta execução |
| `--no-dashboard` / `--no-browser` | Desativa o painel / não abre o navegador |

### Configuração

Os valores padrão ficam em `src/hmai/config.py` e podem ser sobrescritos em `config.yaml`:

```yaml
ollama:
  vision_enabled: true          # leitura de tela por modelo de visão local
  vision_model: "qwen2.5vl:3b"
safety:
  allow_save: false             # nunca salvar sem autorização explícita
discovery:
  enabled: true                 # aprendizado autônomo de lugares, controles e rotas
```

## Status do projeto

Projeto **experimental**. Estado de validação de cada parte:

| Componente | Estado |
|---|---|
| Captura da janela do PCSX2 | Validado no jogo |
| Envio de comandos | Validado no jogo |
| Detecção de diálogo | Calibrado com capturas reais |
| Descoberta autônoma de lugares e rotas | Observado no jogo (23 lugares descobertos); coberto por testes em simulador |
| Leitura de perguntas por modelo de visão | Validado em capturas reais |
| Entrada de nome de animais | Validado apenas em simulador |
| Partida completa sem intervenção | Não comprovado |

## Roteiro

- [x] Captura e envio de comandos
- [x] Aprendizado autônomo de controles
- [x] Descoberta de lugares e rotas
- [x] Leitura de tela com LLM local
- [ ] Validar a entrada de nomes no jogo
- [ ] Rotina diária completa: animais, plantações e envio de produtos
- [ ] Uma estação inteira sem intervenção
- [ ] Gravação de demonstração em vídeo

## Estrutura

```
main.py              ponto de entrada
config.yaml          configuração do usuário
src/hmai/
  capture/           localização da janela e captura
  controller/        botões, envio de comandos, hotkeys
  perception/        cenas, diálogo, templates, OCR
  discovery/         lugares, aprendizado motor, explorador
  intelligence/      raciocínio, escolhas, leitura de tela
  planning/          planejador por utilidade
  navigation/        rotinas e grafo de rotas
  learning/          avaliação de resultados
  memory/            persistência SQLite
  dashboard/         painel web local
data/knowledge/      fatos do jogo, atividades e mapa (com fontes)
tools/               diagnóstico, perfil de entrada, backup
tests/               testes automatizados e jogo simulado
docs/                arquitetura, conhecimento do jogo, diário de desenvolvimento
```

Documentação: [Arquitetura](docs/ARCHITECTURE.md) · [Conhecimento do jogo](docs/GAME_KNOWLEDGE.md) · [Diário de desenvolvimento](docs/DEVLOG.md)

## Testes

```powershell
python -m pytest
```

A suíte cobre percepção, controle, memória, planejamento, navegação, leitura de tela (com um modelo simulado) e um
jogo simulado de ponta a ponta. Os testes nunca chamam o modelo real.

## Solução de problemas

| Sintoma | Ação |
|---|---|
| PCSX2 não encontrado | O jogo precisa estar aberto em uma janela visível |
| Comandos não chegam ao jogo | Verifique o perfil **HMAI-Keyboard** e o foco na janela do PCSX2 |
| Pausa com "PCSX2 sem foco" | Clique na janela do jogo e pressione `F6` |
| Leitura de tela lenta | O Ollama pode ter caído para a CPU; reinicie-o e confira com `ollama ps` |

## Contribuindo

Issues e pull requests são bem-vindos. Antes de enviar, rode a suíte de testes. Para mudanças maiores, abra uma
issue primeiro para discutir a proposta.

## Licença

Distribuído sob a licença MIT. Veja [LICENSE](LICENSE).

## Aviso legal

Projeto independente, educacional e sem fins comerciais, sem afiliação com os detentores da série *Harvest Moon* /
*Story of Seasons*. Todas as marcas pertencem aos seus respectivos titulares. Nenhum arquivo do jogo é distribuído;
use uma cópia obtida legalmente.
