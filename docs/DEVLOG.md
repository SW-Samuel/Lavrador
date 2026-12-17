# Registro de desenvolvimento

## 2026-12-16 · v0.1.0: criação do projeto do zero

### Ambiente encontrado
- Windows 11, Python 3.12.7, OpenCV 4.11, NumPy 1.26, Pillow, PyYAML, pytest, pytesseract (sem o binário Tesseract).
  `mss` não estava instalado (há fallback para Pillow).
- PCSX2 configurado com **Pad1 ligado só ao controle SDL** (sem teclado), por isso foi criado `tools/make_input_profile.py`.
- ISO local: *Harvest Moon - A Wonderful Life - Special Edition (USA)*, que virou o alvo da base de conhecimento.
- PCSX2 **não estava em execução** durante o desenvolvimento.

### Criado e implementado
- Captura (Win32 com validação do executável `pcsx2`, DPI, mss/Pillow, recorte de bordas, fontes offline).
- Controle (SendInput por scancode, gamepad virtual opcional, backend nulo, esperas fatiadas e interrompíveis, linha do tempo com sobreposição, verificação de foco).
- Hotkeys globais F6/F7/F8 (+ F9/F10 no gravador) e leitura XInput que respeita o mapeamento do seu PCSX2.ini.
- Percepção (cenas por kNN, diálogo aprendido + heurístico, templates, OCR + parsers, mudança, confiança).
- Memória SQLite (14 tabelas, persistente entre sessões).
- Conhecimento com status `sourced` / `community` / `hypothesis` e validação de consistência.
- Planejador por utilidade, raciocínio híbrido, conselheiro Ollama restrito e validado.
- Navegação: rotinas com checkpoints, executor com verificação, gravador por demonstração, grafo + Dijkstra.
- Aprendizado: posterior Beta por faixa horária, espera após falhas, marcação para regravação, lições registradas.
- Painel web local (estado, objetivo, plano, próxima atividade, calendário, confiança, decisões, memória, conhecimento, rotulagem, correção do calendário).
- Ferramentas: diagnose, record_routine, calibrate, make_input_profile, backup_memcards, capture_samples.

### Testado (resultados reais)
- `python -m pytest`: **58 passed**. Os testes usam imagens sintéticas e backend nulo.
- `python tools/diagnose.py`: XInput disponível; PCSX2.ini lido; janela do PCSX2 não encontrada (o emulador estava fechado).
  A janela do VS Code com "Harvest" no título foi corretamente rejeitada.
- `python main.py --source <pasta> --no-browser` (dry-run): iniciou pausado sem enviar nada, transmitiu quadros (~2 fps pausado),
  o painel respondeu, "start" ativou a IA, que reobservou porque não havia cenas rotuladas, e "stop" encerrou limpo.
- `python tools/make_input_profile.py`: gerou o perfil com teclado + ligações SDL reais (não instalado no PCSX2).

### Correções feitas a partir dos testes
- O gerador de perfil escrevia `UP` em vez de `Up` (o PCSX2 não reconheceria a ligação). Corrigido.
- A heurística de diálogo disparava em texturas densas, o que faria o agente apertar ✕ sem motivo. Agora ela exige painel uniforme e baixa densidade de bordas.
- Uma pausa durante uma espera era tratada como erro. Agora é um evento normal.
- Acentos corrompidos no log do console redirecionado. Corrigido.

### Ainda NÃO validado / pendente
1. Captura e entrada com o PCSX2 aberto (`tools/diagnose.py --test-input start`).
2. Botões do jogo (✕ avança diálogo etc.) são hipóteses.
3. Exemplos reais de cenas e de diálogo, e templates (`choice_cursor`, `crop_ready`).
4. Gravação das rotinas (nenhuma vem pronta).
5. Regiões e legibilidade do HUD por OCR (requer instalar o Tesseract).
6. Dados de cultivos, festivais e preços da SE (deliberadamente vazios até a verificação).
7. Robustez das rotas gravadas: a reprodução temporizada pode desviar em trajetos longos. Os checkpoints
   detectam o desvio e a rotina é marcada para regravação, mas ainda não há correção em malha fechada pela posição do personagem.

### 2026-12-16 · primeiro contato com o jogo real (PCSX2 aberto, cena de abertura)
- **Bug:** a captura por região de tela pegava a janela que estivesse por cima (o VS Code). Agora a captura
  direta da janela (`PrintWindow` + `PW_RENDERFULLCONTENT`) funciona com o PCSX2/Vulkan encoberto (validado).
- **Bug:** o recorte não removia as barras de menu/status do Qt. Agora ele exclui cinza neutro escuro; validado em 1288×966 (4:3).
- **Descoberta:** no AWL o diálogo não tem caixa, só texto com contorno e uma seta verde de "continuar".
  Criei o template `data/templates/objects/dialog_next__awl.png` a partir da captura real (1,00 com a seta; 0,30 sem ela).
- **Validado:** envio de ✕ pelo teclado **não chega** ao jogo (diferença 0,001), porque o Pad1 só tem SDL. O perfil HMAI-Keyboard
  foi instalado em `PCSX2/inputprofiles`, mas precisa ser carregado no PCSX2 pelo usuário.
- Testes: 59 passed.

### Próximos passos sugeridos
- Validar a entrada no jogo, rotular de 6 a 10 locais e gravar o ciclo mínimo do dia: casa → estábulo → cuidar da vaca → voltar → dormir.
- Correção em malha fechada nas rotas: localizar o personagem por template e corrigir a direção entre checkpoints.
- Detecção de plantas maduras e solo seco por cor, para regar e colher com base no que está na tela.
