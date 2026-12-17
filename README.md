<div align="center">

# 🌾 Lavrador

**Uma IA local e gratuita que aprende a jogar *Harvest Moon: A Wonderful Life* (PS2) do zero, olhando só a tela.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![OpenCV](https://img.shields.io/badge/OpenCV-visão-5C3EE8?logo=opencv&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-LLM_local-000000?logo=ollama&logoColor=white)
![PCSX2](https://img.shields.io/badge/PCSX2-PS2-0A4FA6)
![Windows](https://img.shields.io/badge/Windows-10%2F11-0078D6?logo=windows&logoColor=white)
![Custo](https://img.shields.io/badge/custo-zero-2EA043)

<img src="docs/images/print.png" alt="Painel do Lavrador ao lado da tela do jogo" width="900">

*O painel local: a tela do jogo, o objetivo atual, a percepção com confiança e o porquê de cada atividade.*

</div>

---

## ✨ O que ele faz

O Lavrador roda em ciclos contínuos: **observa → entende → decide → age → confere → aprende**.
Ele não lê a memória do emulador e não vem com rotas prontas. Tudo o que sabe do jogo, ele descobre sozinho.

| | |
|---|---|
| 👀 **Visão contínua** | Captura a janela do PCSX2 a ~20 fps, mesmo atrás de outras janelas, e recorta só a área do jogo. |
| 🎮 **Aprende os controles** | Testa os botões e mede o efeito na tela: qual avança o diálogo, para onde cada direção move a câmera. |
| 🗺️ **Mapeia o mundo** | Reconhece cada lugar pela aparência, separa um do outro pelas transições de tela preta e monta um mapa. |
| 🧭 **Descobre rotas** | Explora por curiosidade e, quando uma sequência de comandos leva a outro lugar, salva como rota que pode repetir. |
| 🧠 **Lê e decide** | Num momento de decisão, um modelo de visão local lê a tela: escolhe a melhor resposta e dá nome aos animais. |
| 📈 **Planeja o dia** | Pesa as atividades da fazenda por utilidade (hora, estação, inventário, sucesso passado) e explica cada escolha. |
| 💾 **Memória** | Guarda lugares, rotas, decisões, lições e desempenho num SQLite local. |

## 🛡️ Segurança primeiro

- Começa **pausado**. **F6** inicia, **F7** pausa e solta todas as teclas na hora, **F8** encerra.
- **Nunca salva o jogo** sem autorização (`safety.allow_save: false`). Se o jogo perguntar se quer salvar, o código
  escolhe "não", mesmo que o modelo sugira o contrário.
- Faz **backup automático dos memory cards** em `backups/` sempre que inicia.
- O modelo de linguagem só pode escolher entre opções e botões de uma lista fechada, validada no código.
- **100% local e gratuito.** Sem APIs pagas e sem internet obrigatória.

## 📊 Status honesto

| Parte | Situação |
|---|---|
| Captura da janela do PCSX2 | ✅ Validada no jogo real |
| Envio de comandos ao jogo | ✅ Validado: o ✕ enviado avançou o diálogo no jogo |
| Detecção de diálogo (texto contornado + seta verde) | ✅ Calibrada com capturas reais |
| Aprender controles, lugares e rotas sozinho | ✅ Visto funcionando no jogo real (descobriu dezenas de lugares); 🧪 também coberto por um simulador nos testes |
| Ler perguntas e escolher respostas com o modelo de visão | ✅ Leu o texto real do jogo (~1 s por leitura na GPU) |
| Dar nome aos animais | 🧪 Testado só no simulador; ainda **não confirmado** na tela real do jogo |
| Jogar uma partida inteira sozinho | ⏳ **Ainda não comprovado** |

## 🚀 Começando

### 1. Instale

```powershell
git clone https://github.com/SW-Samuel/Lavrador.git
cd Lavrador
python -m pip install -r requirements.txt
python -m pytest
```

### 2. Modelo de visão (opcional, recomendado)

Instale o [Ollama](https://ollama.com) e baixe o modelo de visão (cerca de 3 GB, uma vez só):

```powershell
ollama pull qwen2.5vl:3b
```

Sem ele, o Lavrador continua jogando, mas não consegue ler as perguntas e escolhe a opção padrão.
Se ficar lento, rode `ollama ps`: o processador precisa aparecer como **GPU**.

### 3. Prepare o PCSX2

1. **Proteja seu save:** use um memory card separado para os testes. O backup automático é só uma rede de segurança.
2. **Perfil de teclado:** o agente envia teclas, então o Pad1 precisa aceitar teclado:
   ```powershell
   python tools/make_input_profile.py --install
   ```
   Depois selecione o perfil **HMAI-Keyboard** em *Configurações → Controles*. Seu controle continua funcionando.
3. Rode o jogo em **janela**, não em tela cheia exclusiva.

### 4. Confira e jogue

```powershell
python tools/diagnose.py --test-input cross   # confere janela, captura e se a tecla chega ao jogo
python main.py                                # abre o painel em http://127.0.0.1:8765
```

Clique na janela do jogo e aperte **F6**. Para só assistir às decisões sem enviar teclas: `python main.py --dry-run`.

## 🖥️ O painel

Em `http://127.0.0.1:8765`:
- **Tela do jogo**, o estado atual e a confiança da percepção.
- **Mapa aprendido:** os lugares descobertos, com miniaturas, e as rotas entre eles.
- **Atividades:** a utilidade de cada uma ou o motivo exato de estar bloqueada.
- **Decisões, Memória, Eventos e Conhecimento**, com fatos do jogo separados de hipóteses.

## 🧩 Como funciona

```
 PCSX2 ──captura──▶ Percepção ──▶ Estado ──▶ Raciocínio ──▶ Executor ──teclas──▶ PCSX2
                     │  cenas       │         │  reflexos     │
                     │  diálogo     │         │  planejador   ├─ Explorador (curiosidade)
                     │  lugares     ▼         │  LLM de visão ├─ Aprendiz motor
                     └──────────▶ Memória ◀───┴───────────────┴─ Rotinas descobertas
```

```
main.py              ponto de entrada
config.yaml          configuração (padrões em src/hmai/config.py)
src/hmai/
  capture/           janela do PCSX2 e captura
  controller/        botões, envio de teclas, hotkeys
  perception/        cenas, diálogo, templates, OCR
  discovery/         lugares, aprendizado motor, explorador
  intelligence/      raciocínio, escolhas, LLM de visão (Ollama)
  planning/          planejador por utilidade
  navigation/        rotinas e grafo de rotas
  learning/          avaliação de resultados
  memory/            SQLite
  dashboard/         painel web local
data/knowledge/      fatos do jogo, atividades e mapa do vale (com fontes)
tools/               diagnóstico, perfil de teclado, backup, gravação
tests/               testes automatizados, incluindo um jogo simulado
docs/                arquitetura, conhecimento do jogo, diário de desenvolvimento
```

Mais detalhes em [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/GAME_KNOWLEDGE.md](docs/GAME_KNOWLEDGE.md)
e [docs/DEVLOG.md](docs/DEVLOG.md).

## 🔧 Problemas comuns

| Sintoma | O que fazer |
|---|---|
| "PCSX2 não encontrado" | O jogo precisa estar aberto numa janela visível |
| As teclas não chegam | Confira o perfil **HMAI-Keyboard** e deixe a janela do PCSX2 em primeiro plano |
| Pausou com "PCSX2 sem foco" | Clique no jogo e aperte F6 |
| Leitura de tela lenta (dezenas de segundos) | O Ollama caiu para a CPU: reinicie o Ollama e confira com `ollama ps` |

## ⚖️ Aviso

Projeto pessoal e educacional, sem relação com os donos da série. *Harvest Moon* e *A Wonderful Life* são marcas
de seus respectivos titulares. Use seu próprio jogo, de forma legal.
