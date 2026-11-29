# KaAuto

Aplicativo desktop em Python para ler e responder a perguntas de escolha única em quizzes próprios, de teste ou autorizados. O KaAuto encontra o quiz na tela, lê o enunciado e as alternativas e mostra uma sugestão. O modo automático é opcional.

## Instalação no Windows

1. Instale o Python 3.12 de 64 bits com o Python Launcher (`py`).
2. Clone o repositório ou extraia o ZIP da branch principal.

   ```powershell
   git clone https://github.com/socratesmarques/KaAuto.git
   cd KaAuto
   ```

3. Execute `.\iniciar.bat`. Na primeira vez, o script cria `.venv`, instala as dependências e abre o aplicativo. Ao iniciar o monitoramento pela primeira vez, o RapidOCR baixa os modelos ONNX para a pasta de dados do aplicativo. Confira o acesso à internet nessa etapa.

Para instalar e iniciar manualmente:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m kaauto
```

No Linux com sessão gráfica X11, execute `./iniciar.sh` com Python 3.12 e suporte a `venv`. O backend de captura e o clique precisam de uma sessão gráfica interativa. A automação foi implementada para Windows e Linux/X11 na tela principal. Em Wayland, a captura global e a automação podem estar indisponíveis.

## Configuração da API

- **URL base** é `https://api.openai.com/v1` por padrão. O provedor precisa aceitar `POST /chat/completions` e `response_format` com `json_object`.
- **Modelo** é `gpt-4o-mini` por padrão. Use o identificador disponibilizado pelo seu provedor.
- **Chave** pode ser inserida no campo da sessão ou fornecida por `KAAUTO_API_KEY`. A configuração padrão da OpenAI aceita também `OPENAI_API_KEY`. O aplicativo não grava a chave nas preferências, no SQLite ou nos logs. A URL base é validada e exige HTTPS para servidores externos.
- **Conf. p/ clique** define o limite para o modo automático. A porcentagem exibida é a menor entre a confiança do OCR e a estimativa informada pelo modelo. Ela não é uma probabilidade calibrada de acerto.

O provedor recebe o enunciado e as alternativas transcritos. As imagens ficam no aplicativo. O uso de um provedor externo está sujeito à conta e à cobrança desse provedor.

## Uso

1. Abra a tela do participante do Kahoot no navegador do computador. Deixe o enunciado e todas as alternativas visíveis.
2. No KaAuto, selecione **OpenAI** e insira a chave ou configure outro provedor compatível. Clique em **Iniciar**. O KaAuto identifica a tela, o enunciado e a quantidade de alternativas automaticamente. Você pode manter o navegador e o KaAuto lado a lado. A leitura funciona com o quiz visível, inclusive enquanto a janela do KaAuto está em foco.
3. Use a sugestão no modo manual ou marque **Clicar automaticamente** para enviar a resposta na tela principal. O clique exige que o navegador do quiz esteja em foco. Para interromper a automação, desmarque a opção, clique em **Interromper** ou leve o cursor ao canto da tela antes do próximo clique.
4. A aba **Monitor** mostra o texto reconhecido, a sugestão e a latência. A aba **Histórico** guarda as respostas e suas origens mesmo depois de fechar o aplicativo.

O detector reconhece o layout textual do participante com painel claro de enunciado e 2 a 6 botões coloridos, incluindo verdadeiro ou falso. Mover a janela ou mudar a quantidade de alternativas inicia uma nova detecção. Se mais de um quiz estiver visível, o KaAuto dá preferência ao navegador em foco. Quando há ambiguidade ou uma janela cobre o enunciado ou as alternativas, o KaAuto aguarda uma tela de pergunta clara. Perguntas que dependem de imagens, vídeos ou áudio exigem julgamento humano.

Em partidas ao vivo, ative **Mostrar perguntas e respostas nos dispositivos dos participantes** nas configurações do Kahoot. O enunciado e o texto das opções precisam aparecer juntos na tela. [Instruções do Kahoot](https://support.kahoot.com/hc/pt-br/articles/115003197928-Como-ativar-Ver-perguntas-na-tela-do-participante-no-Kahoot-jogos-ao-vivo)

O SQLite e os modelos ficam em `%LOCALAPPDATA%\KaAuto` no Windows e em `~/.local/share/KaAuto` no Linux com a configuração padrão. Para apagar o histórico e o cache, feche o aplicativo e remova `kaauto.sqlite3` e os arquivos auxiliares `-wal` e `-shm`, se existirem.

## Simulador local

Em um terminal separado, inicie o quiz e a API de teste:

```powershell
.\.venv\Scripts\python.exe -m simulator
```

No Linux, use `.venv/bin/python -m simulator`. Abra **http://127.0.0.1:8765** no navegador. No KaAuto, clique em **Simulador local** e em **Iniciar**. A opção preenche a URL e o modelo de teste. Se o KaAuto encontrar o Kahoot enquanto essa configuração estiver ativa, ele mostra o texto e avisa que precisa de um provedor compatível para responder. A API local compara o OCR com um gabarito fixo. A página inclui perguntas com duas, quatro e seis alternativas, respostas reordenadas, uma resposta de baixa confiança e uma resposta atrasada.

## Testes automatizados

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m simulator.benchmark
```

No Linux, substitua `.\.venv\Scripts\python.exe` por `.venv/bin/python`. O benchmark requer uma sessão gráfica com uma única tela e realiza cliques de mouse reais no simulador. Use um desktop de teste durante a execução. O script abre Chromium e testa a detecção pelas capturas de tela, a troca entre duas, quatro e seis opções e o deslocamento do quiz durante a execução. Ele verifica o texto com o gabarito, mede os cliques recebidos pela página, verifica o reaproveitamento de conexão e grava `benchmark-results.json`. Se o Chromium já estiver instalado, passe `--browser` com o caminho do executável. Para reutilizar os modelos baixados, passe `--models-dir` com o caminho da pasta `models` do aplicativo.

## Pipeline e latência

- **Captura e detecção.** O MSS procura o quiz nos monitores, e o OpenCV localiza os botões coloridos alinhados e o painel de enunciado acima deles. O KaAuto verifica a janela que está visível sob esses elementos e reconhece títulos de participante como “Quiz, 11 de 13 - Kahoot!”. Depois de encontrar a pergunta, o aplicativo acompanha a área detectada até 35 vezes por segundo. Uma mudança visual aciona uma nova busca pelo layout. Duas capturas consecutivas semelhantes antecedem o OCR.
- **OCR.** O RapidOCR usa PP-OCRv5 Mobile com reconhecimento latino. Um mosaico das regiões evita uma inferência do detector por alternativa. Para opções curtas, o reconhecimento direto de texto de alto contraste recupera dígitos isolados que o detector pode perder. Há no máximo um OCR em execução para evitar acúmulo de quadros. Uma mudança invalida o trabalho da pergunta anterior.
- **Cache e API.** O SQLite usa um índice por provedor, modelo, enunciado e conjunto de alternativas. O cache guarda o texto da opção e o mapeia à posição atual se a ordem mudar. Quando os pixels dos recortes são idênticos a uma leitura armazenada, uma assinatura visual permite pular o OCR. A API usa um cliente HTTP assíncrono com conexões persistentes. A consulta ainda em andamento é cancelada quando entra outra pergunta.
- **Clique.** O PyAutoGUI atua apenas acima do limite de confiança, quando a janela detectada continua em foco. Uma captura nova verifica se os botões continuam no mesmo lugar e se a pergunta permanece a mesma antes do clique. A mesma pergunta visível não é processada novamente até outra pergunta ou um intervalo efetivamente vazio.
- **Medição.** Captura e detecção se referem ao quadro enviado ao OCR. Estabilização é o intervalo entre o primeiro quadro alterado e o quadro estável. Total mede do primeiro quadro alterado até a resposta ou clique. O tempo da página até o clique é medido à parte no navegador e também inclui a espera pela primeira captura.

A interface roda na thread do Qt. Monitoramento, rede e SQLite rodam em uma thread de trabalho com `asyncio`. O OCR usa uma única thread de execução dedicada.

### Medição de referência

Linux Debian 13, X11/Xvfb em 1440 × 1000, Chromium 156, Python 3.12.14,
CPU AMD EPYC 9V74 com cota de 2 vCPUs, modelos OCR já baixados e API simulada em loopback.

| Cenário | Amostras | Página até o clique |
| --- | ---: | ---: |
| Pergunta nova com consulta à API local | 10 | Mediana 239,4 ms, intervalo 207,5–317,7 ms |
| Repetição com cache textual após rearranjo ou deslocamento | 2 | Mediana 214,6 ms, intervalo 202,6–226,5 ms |
| Repetição com os mesmos pixels, pulando o OCR | 1 | 81,6 ms |

Nas perguntas novas com clique, as medianas por etapa foram **0,36 ms** de captura,
**0,85 ms** de detecção no quadro estável, **29,38 ms** de estabilização,
**156,67 ms** de OCR, **0,85 ms** de cache, **3,26 ms** de API local e
**30,24 ms** de verificação e clique. A estabilização se sobrepõe à captura e à detecção.
O total medido pelo aplicativo teve mediana de **226,40 ms**.

O teste conferiu **15 transcrições e sugestões** com o gabarito e registrou
**13 cliques corretos**. Também verificou a troca de layout durante o monitoramento
e a ausência de cliques duplicados, no modo manual, abaixo do limite de confiança,
após mudança de pergunta durante a consulta e com outra janela em foco. As oito
primeiras requisições compartilharam a mesma conexão TCP. Windows, partidas ao
vivo e APIs externas ficaram fora desta medição.

Em outro teste, com Chromium e KaAuto lado a lado em 1920 × 1080 no Linux/X11,
o aplicativo leu o quiz enquanto a janela do KaAuto estava em foco, sinalizou a
configuração da API de teste, exibiu a sugestão com uma API local compatível e
clicou após o navegador ganhar foco. A geometria de desktop foi testada
com escalas de 100%, 125% e 150% em imagens sintéticas. O backend Win32 foi
testado com chamadas simuladas.
