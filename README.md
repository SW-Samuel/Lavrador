<div align="center">

<img src="docs/images/banner.svg" alt="Lavrador: uma IA que aprende a cuidar da fazenda sozinha" width="100%">

### Uma IA local e gratuita que aprende a jogar *Harvest Moon: A Wonderful Life* (PS2) do zero, olhando só a tela.

Sem ler a memória do emulador. Sem rotas prontas. Sem API paga.<br>
Ela descobre os controles, mapeia o vale, lê as conversas e decide sozinha.

<br>

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)
![OpenCV](https://img.shields.io/badge/OpenCV-visão-5C3EE8?style=for-the-badge&logo=opencv&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-LLM_local-000000?style=for-the-badge&logo=ollama&logoColor=white)
![PCSX2](https://img.shields.io/badge/PCSX2-PS2-0A4FA6?style=for-the-badge&logo=playstation&logoColor=white)
![Custo](https://img.shields.io/badge/custo-R$_0-2EA043?style=for-the-badge)

**[Ver em ação](#-em-ação)** · **[Como funciona](#-como-ele-pensa)** · **[Começar](#-começando)** · **[Status](#-status-honesto)** · **[Roteiro](#%EF%B8%8F-roteiro)**

</div>

---

## 🎬 Em ação

<div align="center">
<img src="docs/images/print.png" alt="Painel do Lavrador ao lado da tela do jogo" width="95%">
<br>
<sub>O painel local em tempo real: a tela do jogo, o lugar reconhecido com a confiança, o objetivo atual e o porquê de cada atividade.</sub>
</div>

## 💡 A ideia

A maioria dos bots de jogo segue um roteiro escrito à mão, ou lê a memória do jogo para saber onde está.
O Lavrador começa **sem saber nada**, como uma pessoa jogando pela primeira vez:

> *"Que botão faz o texto andar? Para onde essa direção me leva? Já estive neste lugar?
> O que essa pessoa está me perguntando, e qual a melhor resposta?"*

Ele responde essas perguntas **testando, medindo e lembrando**. Tudo roda na sua máquina.

## ✨ O que ele sabe fazer

<table>
<tr>
<td width="50%" valign="top">

### 👀 Enxerga
Captura o PCSX2 a ~20 fps, mesmo com a janela atrás de outras, e recorta só a área do jogo.

### 🎮 Aprende os controles
Aperta botões e **mede** o que muda na tela: qual avança o diálogo, para onde cada direção leva.

### 🗺️ Mapeia o mundo
Reconhece lugares pela aparência e usa as transições de tela preta para saber quando mudou de área.

</td>
<td width="50%" valign="top">

### 🧭 Descobre caminhos
Explora por **curiosidade**. Quando uma sequência de comandos leva a outro lugar, ele grava como rota que pode repetir.

### 🧠 Lê e decide
Um modelo de visão local lê a tela nas decisões: **escolhe a melhor resposta** e **dá nome aos animais**.

### 📈 Planeja o dia
Pesa as atividades da fazenda por utilidade e **explica cada escolha** no painel.

</td>
</tr>
</table>

## 🔄 Como ele pensa

```mermaid
flowchart LR
    A["🖥️ PCSX2"] -->|captura ~20 fps| B["👀 Percepção<br/>lugar · diálogo · mudança"]
    B --> C["📋 Estado"]
    C --> D{"🧠 Raciocínio"}
    D -->|reflexo| E1["💬 avançar diálogo"]
    D -->|pergunta ou nome| E2["🔎 LLM de visão<br/>lê e escolhe"]
    D -->|tempo livre| E3["🧭 explorar ou<br/>fazer atividade"]
    E1 & E2 & E3 -->|teclas| A
    E3 --> F[("💾 Memória<br/>lugares · rotas · lições")]
    F --> D
```

Cada ciclo: **observa → entende → decide → age → confere → aprende**. Se algo dá errado, ele anota a lição e
tenta outra coisa na próxima vez.

## 🛡️ Feito para não estragar seu save

| | |
|---|---|
| ⏸️ | Começa **pausado**. **F6** inicia · **F7** pausa e solta todas as teclas na hora · **F8** encerra |
| 💾 | **Nunca salva o jogo** sem autorização. Se o jogo perguntar, o código escolhe "não", mesmo que o modelo sugira "sim" |
| 🗂️ | Faz **backup automático dos memory cards** toda vez que inicia |
| 🔒 | O modelo só escolhe entre opções e botões de uma **lista fechada**, validada no código |
| 🌐 | **100% local.** Sem APIs pagas e sem internet obrigatória |

## 📊 Status honesto

| Parte | Situação |
|---|---|
| Captura da janela do PCSX2 | ✅ Validada no jogo real |
| Envio de comandos ao jogo | ✅ Validado: o ✕ enviado avançou o diálogo |
| Detecção de diálogo (texto contornado + seta verde) | ✅ Calibrada com capturas reais |
| Aprender controles, lugares e rotas sozinho | ✅ Visto no jogo real: descobriu 23 lugares e várias rotas |
| Ler perguntas com o modelo de visão | ✅ Leu o texto real do jogo em ~1 s por leitura (GPU) |
| Dar nome aos animais | 🧪 Testado só no simulador |
| Jogar uma partida inteira sozinho | ⏳ Ainda não comprovado |

## 🚀 Começando

<details open>
<summary><b>1. Instale</b></summary>

```powershell
git clone https://github.com/SW-Samuel/Lavrador.git
cd Lavrador
python -m pip install -r requirements.txt
```
</details>

<details>
<summary><b>2. Modelo de visão (opcional, recomendado)</b></summary>

Instale o [Ollama](https://ollama.com) e baixe o modelo (cerca de 3 GB, uma vez só):

```powershell
ollama pull qwen2.5vl:3b
```

Sem ele, o Lavrador continua jogando, mas não lê as perguntas e escolhe a opção padrão.
Se a leitura ficar lenta, rode `ollama ps`: o processador precisa aparecer como **GPU**.
</details>

<details>
<summary><b>3. Prepare o PCSX2</b></summary>

1. **Proteja seu save:** use um memory card separado para os testes.
2. **Perfil de teclado:** o agente envia teclas, então o Pad1 precisa aceitar teclado:
   ```powershell
   python tools/make_input_profile.py --install
   ```
   Depois selecione o perfil **HMAI-Keyboard** em *Configurações → Controles*. Seu controle continua funcionando.
3. Rode o jogo em **janela**, não em tela cheia exclusiva.
</details>

<details>
<summary><b>4. Confira e jogue</b></summary>

```powershell
python tools/diagnose.py --test-input cross   # confere janela, captura e se a tecla chega ao jogo
python main.py                                # abre o painel em http://127.0.0.1:8765
```

Clique na janela do jogo e aperte **F6**. Para só assistir às decisões sem enviar teclas: `python main.py --dry-run`.
</details>

## 🖥️ O painel

Em `http://127.0.0.1:8765`:

- **Tela do jogo**, com o estado atual e a confiança da percepção
- **Mapa aprendido**: os lugares descobertos, com miniaturas, e as rotas entre eles
- **Atividades**: a utilidade de cada uma ou o motivo exato de estar bloqueada
- **Decisões, Memória, Eventos e Conhecimento**, com fatos do jogo separados de hipóteses

## 🗺️ Roteiro

- [x] Capturar o jogo e enviar comandos
- [x] Aprender controles sozinho
- [x] Descobrir lugares e rotas sozinho
- [x] Ler perguntas e escolher respostas com IA local
- [ ] Confirmar a tela de nome dos animais no jogo real
- [ ] Rotina diária completa: cuidar dos animais, regar e enviar produtos
- [ ] Jogar uma estação inteira sem ajuda
- [ ] Gravar um vídeo do agente jogando sozinho

<details>
<summary><b>📁 Estrutura do projeto</b></summary>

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

Mais detalhes em [ARCHITECTURE](docs/ARCHITECTURE.md), [GAME_KNOWLEDGE](docs/GAME_KNOWLEDGE.md) e [DEVLOG](docs/DEVLOG.md).
</details>

<details>
<summary><b>🔧 Problemas comuns</b></summary>

| Sintoma | O que fazer |
|---|---|
| "PCSX2 não encontrado" | O jogo precisa estar aberto numa janela visível |
| As teclas não chegam | Confira o perfil **HMAI-Keyboard** e deixe a janela do PCSX2 em primeiro plano |
| Pausou com "PCSX2 sem foco" | Clique no jogo e aperte F6 |
| Leitura de tela lenta (dezenas de segundos) | O Ollama caiu para a CPU: reinicie o Ollama e confira com `ollama ps` |
</details>

---

<div align="center">

**Gostou da ideia? Deixe uma ⭐. Isso ajuda o projeto a chegar em mais gente.**

<sub>Projeto pessoal e educacional, sem relação com os donos da série. *Harvest Moon* e *A Wonderful Life*
são marcas de seus respectivos titulares. Use seu próprio jogo, de forma legal.</sub>

</div>
